from __future__ import annotations

import math
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_rules_read, ensure_rules_write
from app.db.database import get_db
from app.models.rule import Rule, RuleCategory, RuleSeverity
from app.models.rule_performance_daily import RulePerformanceDaily
from app.models.transaction import Transaction, TransactionStatus
from app.rules import evaluate_rule_conditions, get_rule_templates
from app.schemas.rules import (
    RuleCreateRequest,
    RuleReorderRequest,
    RuleTestRequest,
    RuleToggleRequest,
    RuleUpdateRequest,
)

router = APIRouter()


def _enum_to_value(v: Any) -> Any:
    return getattr(v, "value", v)


@router.get("")
async def list_rules(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    category: Optional[str] = None,
    severity: Optional[str] = None,
    is_active: Optional[bool] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_read(principal)
    query = select(Rule)
    if category:
        try:
            query = query.where(Rule.category == RuleCategory(category))
        except Exception:
            pass
    if severity:
        try:
            query = query.where(Rule.severity == RuleSeverity(severity))
        except Exception:
            pass
    if is_active is not None:
        query = query.where(Rule.is_active == is_active)

    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_i = int(total or 0)
    pages = max(1, math.ceil(total_i / page_size))
    offset = (page - 1) * page_size

    rows = (await session.execute(query.order_by(Rule.priority.desc()).offset(offset).limit(page_size))).scalars().all()
    items = []
    for r in rows:
        items.append(
            {
                "id": str(r.id),
                "name": r.name,
                "description": r.description,
                "category": _enum_to_value(r.category),
                "severity": _enum_to_value(r.severity),
                "priority": r.priority,
                "hit_count": r.hit_count,
                "false_positive_rate": float(r.false_positive_rate) if r.false_positive_rate is not None else None,
                "is_active": r.is_active,
                "conditions": r.conditions,
                "actions": r.actions,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )

    return {"items": items, "total": total_i, "page": page, "pages": pages}


@router.get("/templates")
async def templates(principal: dict[str, Any] = Depends(get_current_principal)) -> list[dict[str, Any]]:
    ensure_rules_read(principal)
    return get_rule_templates()


@router.post("")
async def create_rule(
    payload: RuleCreateRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_write(principal)
    try:
        r = Rule(
            name=payload.name,
            description=payload.description,
            category=RuleCategory(payload.category),
            conditions=payload.conditions or {},
            actions=payload.actions or {},
            severity=RuleSeverity(payload.severity),
            is_active=payload.is_active,
            priority=payload.priority,
            hit_count=payload.hit_count,
            false_positive_rate=payload.false_positive_rate,
            created_by=principal.get("id"),
        )
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid payload: {e}")

    session.add(r)
    await session.commit()
    return {"id": str(r.id)}


@router.get("/{id}")
async def get_rule(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_read(principal)
    r = await session.scalar(select(Rule).where(Rule.id == id))
    if not r:
        raise HTTPException(status_code=404, detail="Rule not found")
    return {
        "id": str(r.id),
        "name": r.name,
        "description": r.description,
        "category": _enum_to_value(r.category),
        "conditions": r.conditions,
        "actions": r.actions,
        "severity": _enum_to_value(r.severity),
        "is_active": r.is_active,
        "priority": r.priority,
        "hit_count": r.hit_count,
        "false_positive_rate": float(r.false_positive_rate) if r.false_positive_rate is not None else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


@router.put("/{id}")
async def update_rule(
    id: str,
    payload: RuleUpdateRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_write(principal)
    r = await session.scalar(select(Rule).where(Rule.id == id))
    if not r:
        raise HTTPException(status_code=404, detail="Rule not found")
    data = payload.model_dump(exclude_unset=True)
    for field in ["name", "description", "conditions", "actions", "is_active", "priority", "hit_count", "false_positive_rate"]:
        if field in data:
            setattr(r, field, data[field])
    if "category" in data and data["category"] is not None:
        r.category = RuleCategory(data["category"])
    if "severity" in data and data["severity"] is not None:
        r.severity = RuleSeverity(data["severity"])
    await session.commit()
    return {"status": "ok"}


@router.delete("/{id}")
async def delete_rule(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_write(principal)
    r = await session.scalar(select(Rule).where(Rule.id == id))
    if not r:
        raise HTTPException(status_code=404, detail="Rule not found")
    r.is_active = False
    await session.commit()
    return {"status": "deleted"}


@router.put("/{id}/toggle")
async def toggle_rule(
    id: str,
    payload: RuleToggleRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_write(principal)
    r = await session.scalar(select(Rule).where(Rule.id == id))
    if not r:
        raise HTTPException(status_code=404, detail="Rule not found")
    r.is_active = payload.is_active
    await session.commit()
    return {"status": "ok", "is_active": r.is_active}


@router.put("/reorder")
async def reorder_rules(
    payload: RuleReorderRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    """Bulk priority reorder: items [{id, priority}, ...]."""
    ensure_rules_write(principal)
    items = payload.items
    updated = 0
    for item in items:
        row = await session.scalar(select(Rule).where(Rule.id == item.id))
        if row is None:
            continue
        row.priority = int(item.priority)
        updated += 1
    await session.commit()
    return {"status": "ok", "updated": updated}


@router.post("/{id}/test")
async def test_rule(
    id: str,
    payload: RuleTestRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_read(principal)
    r = await session.scalar(select(Rule).where(Rule.id == id))
    if not r:
        raise HTTPException(status_code=404, detail="Rule not found")

    sample_tx = payload.transaction or payload.sample or (payload.model_extra or {})
    if not isinstance(sample_tx, dict):
        raise HTTPException(status_code=422, detail="transaction must be an object")

    matched = evaluate_rule_conditions(r.conditions or {}, sample_tx)

    # Estimate hit rate + false positive rate over recent data.
    # PRD note: this is an estimate; we do not mutate rule stats here.
    from datetime import datetime, timedelta, timezone

    lookback_days = int(payload.lookback_days)
    max_samples = int(payload.max_samples)
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    q = (
        select(Transaction)
        .where(Transaction.created_at >= cutoff)
        .order_by(Transaction.created_at.desc())
        .limit(max_samples)
    )
    rows = (await session.execute(q)).scalars().all()

    hit = 0
    false_pos = 0
    for t in rows:
        tx_dict = {
            "amount": float(t.amount) if t.amount is not None else None,
            "channel": getattr(t.channel, "value", t.channel),
            "status": getattr(t.status, "value", t.status),
            "country_code": t.country_code,
            "hour_of_day": int((t.processed_at or t.created_at).hour) if (t.processed_at or t.created_at) else None,
            "is_weekend": bool(((t.processed_at or t.created_at).weekday() >= 5) if (t.processed_at or t.created_at) else False),
            "is_round_amount": bool(abs(float(t.amount or 0) - round(float(t.amount or 0))) < 1e-9),
        }
        if evaluate_rule_conditions(r.conditions or {}, tx_dict):
            hit += 1
            if t.status != TransactionStatus.flagged:
                false_pos += 1

    estimated_hit_rate = (hit / len(rows)) if rows else 0.0
    estimated_false_positive_rate = (false_pos / hit) if hit else 0.0

    return {
        "rule_id": id,
        "matched": matched,
        "estimated_hit_rate": float(estimated_hit_rate),
        "estimated_false_positive_rate": float(estimated_false_positive_rate),
        "sample_size": len(rows),
        "lookback_days": lookback_days,
    }


@router.get("/{id}/performance")
async def performance(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_read(principal)
    r = await session.scalar(select(Rule).where(Rule.id == id))
    if not r:
        raise HTTPException(status_code=404, detail="Rule not found")
    trend_rows = (
        await session.execute(
            select(RulePerformanceDaily)
            .where(RulePerformanceDaily.rule_id == r.id)
            .order_by(RulePerformanceDaily.day.desc())
            .limit(30)
        )
    ).scalars().all()
    trend = [
        {
            "day": t.day.isoformat(),
            "evaluations": int(t.evaluations or 0),
            "hits": int(t.hits or 0),
            "false_positives": int(t.false_positives or 0),
            "false_positive_rate": float(t.false_positive_rate or 0.0),
        }
        for t in reversed(trend_rows)
    ]
    return {
        "rule_id": id,
        "hit_count": int(r.hit_count or 0),
        "false_positive_rate": float(r.false_positive_rate) if r.false_positive_rate is not None else 0.0,
        "trend": trend,
    }


@router.get("/{id}/performance-trend")
async def performance_trend(
    id: str,
    days: int = Query(30, ge=1, le=365),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_rules_read(principal)
    r = await session.scalar(select(Rule).where(Rule.id == id))
    if not r:
        raise HTTPException(status_code=404, detail="Rule not found")
    rows = (
        await session.execute(
            select(RulePerformanceDaily)
            .where(RulePerformanceDaily.rule_id == r.id)
            .order_by(RulePerformanceDaily.day.desc())
            .limit(days)
        )
    ).scalars().all()
    items = [
        {
            "day": x.day.isoformat(),
            "evaluations": int(x.evaluations or 0),
            "hits": int(x.hits or 0),
            "false_positives": int(x.false_positives or 0),
            "false_positive_rate": float(x.false_positive_rate or 0.0),
        }
        for x in reversed(rows)
    ]
    return {"rule_id": id, "items": items}

