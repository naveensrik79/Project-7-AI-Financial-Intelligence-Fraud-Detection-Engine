from __future__ import annotations

import datetime
import math
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_risk_read, ensure_risk_write
from app.db.database import get_db
from app.models.entity import Entity, RiskLevel
from app.models.risk_score import RiskScore
from app.services.risk_scoring_service import recompute_entity_risk

router = APIRouter()


@router.get("/distribution")
async def distribution(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> Dict[str, int]:
    ensure_risk_read(principal)
    tiers = ["low", "medium", "high", "critical"]
    rows = await session.execute(
        select(Entity.risk_level, func.count(Entity.id)).group_by(Entity.risk_level)
    )
    counts: Dict[str, int] = {t: 0 for t in tiers}
    for rl, c in rows.all():
        k = getattr(rl, "value", rl)
        counts[str(k)] = int(c or 0)
    return counts


@router.get("/top-risk")
async def top_risk(n: int = Query(10, ge=1, le=200), session: AsyncSession = Depends(get_db)) -> List[dict[str, Any]]:
    rows = (await session.execute(select(Entity).order_by(Entity.risk_score.desc()).limit(n))).scalars().all()
    out: List[dict[str, Any]] = []
    for e in rows:
        out.append(
            {
                "id": str(e.id),
                "external_id": e.external_id,
                "name": e.name,
                "risk_score": float(e.risk_score) if e.risk_score is not None else 0.0,
                "risk_level": getattr(e.risk_level, "value", e.risk_level),
            }
        )
    return out


@router.get("/entity/{entity_id}")
async def entity_risk_profile(
    entity_id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> Dict[str, Any]:
    ensure_risk_read(principal)
    e = await session.scalar(select(Entity).where(Entity.id == entity_id))
    if not e:
        # contract-friendly empty profile rather than 404 for UI resilience
        return {
            "entity_id": entity_id,
            "risk_score": 0.0,
            "risk_level": RiskLevel.low.value,
            "kyc_status": None,
            "contributing_factors": [],
        }

    latest = await session.scalar(
        select(RiskScore).where(RiskScore.entity_id == entity_id).order_by(RiskScore.created_at.desc()).limit(1)
    )
    component_scores = latest.component_scores if latest and isinstance(latest.component_scores, dict) else {}
    factors = latest.risk_factors if latest and isinstance(latest.risk_factors, list) else []
    return {
        "entity_id": str(e.id),
        "entity_name": e.name,
        "risk_score": float(e.risk_score) if e.risk_score is not None else 0.0,
        "risk_level": getattr(e.risk_level, "value", e.risk_level),
        "kyc_status": getattr(e.kyc_status, "value", e.kyc_status) if hasattr(e, "kyc_status") else None,
        "component_scores": component_scores,
        "contributing_factors": factors,
        "is_watchlisted": bool(e.is_watchlisted),
    }


@router.get("/entity/{entity_id}/history")
async def entity_risk_history(entity_id: str, limit: int = Query(50, ge=1, le=500), session: AsyncSession = Depends(get_db)) -> List[Dict[str, Any]]:
    rows = (
        await session.execute(
            select(RiskScore)
            .where(RiskScore.entity_id == entity_id)
            .order_by(RiskScore.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()

    return [
        {
            "id": str(r.id),
            "entity_id": str(r.entity_id),
            "transaction_id": str(r.transaction_id) if r.transaction_id else None,
            "overall_score": float(r.overall_score),
            "component_scores": r.component_scores,
            "risk_factors": r.risk_factors,
            "model_version": r.model_version,
            "explanation": r.explanation,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "trend_point": {
                "ts": r.created_at.isoformat() if r.created_at else None,
                "score": float(r.overall_score),
            },
        }
        for r in reversed(rows)
    ]


@router.get("/entity/{entity_id}/trend")
async def entity_risk_trend(
    entity_id: str,
    days: int = Query(30, ge=1, le=365),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_risk_read(principal)
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    rows = (
        await session.execute(
            select(RiskScore)
            .where(RiskScore.entity_id == entity_id)
            .where(RiskScore.created_at >= cutoff)
            .order_by(RiskScore.created_at.asc())
        )
    ).scalars().all()
    items = [
        {
            "ts": r.created_at.isoformat() if r.created_at else None,
            "overall_score": float(r.overall_score),
            "component_scores": r.component_scores if isinstance(r.component_scores, dict) else {},
        }
        for r in rows
    ]
    return {"entity_id": entity_id, "days": days, "items": items}


@router.post("/calculate")
async def calculate_risk(
    body: Dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> Dict[str, Any]:
    ensure_risk_write(principal)
    entity_id = body.get("entity_id")
    if not entity_id:
        return {"status": "error", "detail": "entity_id is required"}

    e = await session.scalar(select(Entity).where(Entity.id == entity_id))
    if not e:
        raise HTTPException(status_code=404, detail="Entity not found")

    latest = await recompute_entity_risk(session=session, entity=e, reason="manual_calculate")
    await session.commit()
    overall = float(latest.overall_score)
    component_scores = latest.component_scores if isinstance(latest.component_scores, dict) else {}
    risk_factors = latest.risk_factors if isinstance(latest.risk_factors, list) else []
    model_version = latest.model_version

    return {
        "entity_id": str(entity_id),
        "overall_score": overall,
        "component_scores": component_scores,
        "risk_factors": risk_factors,
        "model_version": model_version,
        "risk_level": getattr(e.risk_level, "value", e.risk_level),
    }

