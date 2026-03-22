from __future__ import annotations

import math
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, or_, cast, String
from sqlalchemy.ext.asyncio import AsyncSession

from typing import Literal
from pydantic import BaseModel

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_entities_read, ensure_entities_write
from app.db.database import get_db
from app.models.entity import Entity, EntityType, KYCStatus, RiskLevel
from app.models.transaction import Transaction
from app.models.fraud_alert import FraudAlert
from app.models.case import Case
from app.models.risk_score import RiskScore
from app.models.watchlist import Watchlist, WatchlistType
from app.services.watchlist_service import screen_entity as screen_entity_watchlist

router = APIRouter()


class WatchlistActionRequest(BaseModel):
    action: Literal["add", "remove"]
    reason: Optional[str] = None


def _enum_to_value(v: Any) -> Any:
    return getattr(v, "value", v)


@router.post("")
async def create_entity(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_entities_write(principal)
    required = {"entity_type", "name"}
    if not required.issubset(payload.keys()):
        raise HTTPException(status_code=422, detail=f"Missing fields: {sorted(required - payload.keys())}")
    try:
        e = Entity(
            external_id=payload.get("external_id"),
            entity_type=EntityType(str(payload["entity_type"])),
            name=str(payload["name"]),
            email=payload.get("email"),
            phone=payload.get("phone"),
            country_code=payload.get("country_code"),
            kyc_status=KYCStatus(str(payload.get("kyc_status", "pending"))),
            metadata_json=payload.get("metadata") or {},
        )
    except Exception as ex:
        raise HTTPException(status_code=422, detail=f"Invalid payload: {ex}")
    session.add(e)
    await session.flush()
    matches = await screen_entity_watchlist(session=session, entity=e, threshold=0.8, create_alerts=False)
    await session.commit()
    return {"id": str(e.id), "is_watchlisted": bool(e.is_watchlisted), "watchlist_matches": len(matches)}


@router.get("")
async def list_entities(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    search: Optional[str] = None,
    entity_type: Optional[str] = None,
    risk_level: Optional[str] = None,
    kyc_status: Optional[str] = None,
    watchlisted: Optional[bool] = None,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    query = select(Entity)
    if entity_type:
        try:
            query = query.where(Entity.entity_type == EntityType(entity_type))
        except Exception:
            pass
    if risk_level:
        try:
            query = query.where(Entity.risk_level == RiskLevel(risk_level))
        except Exception:
            pass
    if kyc_status:
        try:
            query = query.where(Entity.kyc_status == KYCStatus(kyc_status))
        except Exception:
            pass
    if watchlisted is not None:
        query = query.where(Entity.is_watchlisted == watchlisted)
    if search:
        s = f"%{search.strip()}%"
        query = query.where(
            or_(
                Entity.name.ilike(s),
                Entity.external_id.ilike(s),
                Entity.email.ilike(s),
                cast(Entity.id, String).ilike(s),
            )
        )

    count = await session.scalar(select(func.count()).select_from(query.subquery()))
    total = int(count or 0)
    pages = max(1, math.ceil(total / page_size))
    offset = (page - 1) * page_size

    rows = (await session.execute(query.order_by(Entity.created_at.desc()).offset(offset).limit(page_size))).scalars().all()

    items = [
        {
            "id": str(e.id),
            "external_id": e.external_id,
            "name": e.name,
            "entity_type": _enum_to_value(e.entity_type),
            "risk_score": float(e.risk_score) if e.risk_score is not None else 0.0,
            "risk_level": _enum_to_value(e.risk_level),
            "kyc_status": _enum_to_value(e.kyc_status),
            "is_watchlisted": bool(e.is_watchlisted),
            "metadata": e.metadata_json,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in rows
    ]

    return {"items": items, "total": total, "page": page, "pages": pages}


@router.get("/{id}")
async def entity_detail(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_entities_read(principal)
    e = await session.scalar(select(Entity).where(Entity.id == id))
    if not e:
        raise HTTPException(status_code=404, detail="Entity not found")

    last_alerts = (await session.execute(
        select(FraudAlert).where(FraudAlert.entity_id == e.id).order_by(FraudAlert.created_at.desc()).limit(5)
    )).scalars().all()
    last_transactions = (await session.execute(
        select(Transaction).where(
            or_(Transaction.source_entity_id == e.id, Transaction.destination_entity_id == e.id)
        ).order_by(Transaction.processed_at.desc()).limit(20)
    )).scalars().all()
    recent_risk_scores = (await session.execute(
        select(RiskScore).where(RiskScore.entity_id == e.id).order_by(RiskScore.created_at.desc()).limit(30)
    )).scalars().all()

    alert_ids = [a.id for a in last_alerts]
    recent_cases = (await session.execute(select(Case).order_by(Case.created_at.desc()).limit(300))).scalars().all()
    case_items: list[dict[str, Any]] = []
    alert_id_set = {str(aid) for aid in alert_ids}
    for c in recent_cases:
        c_alert_ids = [str(x) for x in (c.alert_ids or [])]
        if alert_id_set.intersection(set(c_alert_ids)):
            case_items.append(
                {
                    "id": str(c.id),
                    "case_number": c.case_number,
                    "title": c.title,
                    "status": _enum_to_value(c.status),
                    "priority": _enum_to_value(c.priority),
                    "created_at": c.created_at.isoformat() if c.created_at else None,
                }
            )
        if len(case_items) >= 20:
            break

    # Behavioral profile from recent transactions (simple but deterministic)
    amounts = [float(t.amount or 0) for t in last_transactions]
    channels: dict[str, int] = {}
    countries: dict[str, int] = {}
    hourly: dict[str, int] = {str(h): 0 for h in range(24)}
    for t in last_transactions:
        ch = str(_enum_to_value(t.channel))
        channels[ch] = channels.get(ch, 0) + 1
        cc = (t.country_code or "unknown").upper()
        countries[cc] = countries.get(cc, 0) + 1
        if t.processed_at is not None:
            hourly[str(t.processed_at.hour)] = hourly.get(str(t.processed_at.hour), 0) + 1

    avg_amount = (sum(amounts) / len(amounts)) if amounts else 0.0
    max_amount = max(amounts) if amounts else 0.0
    min_amount = min(amounts) if amounts else 0.0

    # Network connections around this entity.
    out_rows = await session.execute(
        select(Transaction.destination_entity_id, func.count(Transaction.id).label("weight"))
        .where(Transaction.source_entity_id == e.id, Transaction.destination_entity_id.isnot(None))
        .group_by(Transaction.destination_entity_id)
        .order_by(func.count(Transaction.id).desc())
        .limit(40)
    )
    in_rows = await session.execute(
        select(Transaction.source_entity_id, func.count(Transaction.id).label("weight"))
        .where(Transaction.destination_entity_id == e.id, Transaction.source_entity_id.isnot(None))
        .group_by(Transaction.source_entity_id)
        .order_by(func.count(Transaction.id).desc())
        .limit(40)
    )
    neighbor_ids = {str(x[0]) for x in out_rows.all() if x[0] is not None}.union(
        {str(x[0]) for x in in_rows.all() if x[0] is not None}
    )
    neighbors = []
    if neighbor_ids:
        neighbors = (await session.execute(select(Entity).where(Entity.id.in_(list(neighbor_ids))))).scalars().all()
    neighbor_map = {str(n.id): n for n in neighbors}
    network_nodes = [
        {
            "id": e.external_id or str(e.id),
            "name": e.name,
            "risk_score": float(e.risk_score or 0.0),
            "risk_level": _enum_to_value(e.risk_level),
            "is_primary": True,
        }
    ]
    for n in neighbors:
        network_nodes.append(
            {
                "id": n.external_id or str(n.id),
                "name": n.name,
                "risk_score": float(n.risk_score or 0.0),
                "risk_level": _enum_to_value(n.risk_level),
                "is_primary": False,
            }
        )
    network_edges: list[dict[str, Any]] = []
    for n_id, w in out_rows.all():
        if n_id is None:
            continue
        n = neighbor_map.get(str(n_id))
        if not n:
            continue
        network_edges.append(
            {
                "source": e.external_id or str(e.id),
                "target": n.external_id or str(n.id),
                "weight": int(w or 0),
            }
        )
    for n_id, w in in_rows.all():
        if n_id is None:
            continue
        n = neighbor_map.get(str(n_id))
        if not n:
            continue
        network_edges.append(
            {
                "source": n.external_id or str(n.id),
                "target": e.external_id or str(e.id),
                "weight": int(w or 0),
            }
        )

    return {
        "id": str(e.id),
        "external_id": e.external_id,
        "name": e.name,
        "entity_type": _enum_to_value(e.entity_type),
        "email": e.email,
        "phone": e.phone,
        "country_code": e.country_code,
        "risk_score": float(e.risk_score) if e.risk_score is not None else 0.0,
        "risk_level": _enum_to_value(e.risk_level),
        "is_watchlisted": bool(e.is_watchlisted),
        "kyc_status": _enum_to_value(e.kyc_status),
        "metadata": e.metadata_json,
        "recent_alerts": [
            {"id": str(a.id), "title": a.title, "severity": _enum_to_value(a.severity), "status": _enum_to_value(a.status)}
            for a in last_alerts
        ],
        "recent_transactions": [
            {
                "id": str(t.id),
                "external_id": t.external_id,
                "amount": float(t.amount) if t.amount is not None else 0.0,
                "status": _enum_to_value(t.status),
                "channel": _enum_to_value(t.channel),
                "country_code": t.country_code,
                "processed_at": t.processed_at.isoformat() if t.processed_at else None,
            }
            for t in last_transactions
        ],
        "recent_cases": case_items,
        "risk_profile": {
            "latest_score": float(recent_risk_scores[0].overall_score) if recent_risk_scores else float(e.risk_score or 0.0),
            "latest_components": (recent_risk_scores[0].component_scores if recent_risk_scores else {}),
            "contributing_factors": (recent_risk_scores[0].risk_factors if recent_risk_scores else []),
            "history": [
                {
                    "id": str(rs.id),
                    "overall_score": float(rs.overall_score),
                    "component_scores": rs.component_scores,
                    "risk_factors": rs.risk_factors,
                    "created_at": rs.created_at.isoformat() if rs.created_at else None,
                }
                for rs in recent_risk_scores
            ],
        },
        "behavioral_profile": {
            "transactions_observed": len(last_transactions),
            "avg_amount": avg_amount,
            "min_amount": min_amount,
            "max_amount": max_amount,
            "channel_distribution": channels,
            "country_distribution": countries,
            "hourly_pattern": hourly,
        },
        "network_connections": {"nodes": network_nodes, "edges": network_edges},
    }


@router.get("/{id}/transactions")
async def entity_transactions(id: str, session: AsyncSession = Depends(get_db), principal: dict[str, Any] = Depends(get_current_principal)) -> list[dict[str, Any]]:
    rows = (await session.execute(
        select(Transaction)
        .where(Transaction.source_entity_id == id)
        .order_by(Transaction.processed_at.desc())
        .limit(50)
    )).scalars().all()
    return [
        {"id": str(t.id), "external_id": t.external_id, "amount": float(t.amount) if t.amount is not None else None, "status": _enum_to_value(t.status), "processed_at": t.processed_at.isoformat() if t.processed_at else None}
        for t in rows
    ]


@router.get("/{id}/alerts")
async def entity_alerts(id: str, session: AsyncSession = Depends(get_db), principal: dict[str, Any] = Depends(get_current_principal)) -> list[dict[str, Any]]:
    ensure_entities_read(principal)
    rows = (await session.execute(
        select(FraudAlert)
        .where(FraudAlert.entity_id == id)
        .order_by(FraudAlert.created_at.desc())
        .limit(50)
    )).scalars().all()
    return [
        {"id": str(a.id), "title": a.title, "severity": _enum_to_value(a.severity), "status": _enum_to_value(a.status), "created_at": a.created_at.isoformat() if a.created_at else None}
        for a in rows
    ]


@router.get("/{id}/risk-profile")
async def entity_risk_profile(id: str, session: AsyncSession = Depends(get_db), principal: dict[str, Any] = Depends(get_current_principal)) -> dict[str, Any]:
    ensure_entities_read(principal)
    e = await session.scalar(select(Entity).where(Entity.id == id))
    if not e:
        raise HTTPException(status_code=404, detail="Entity not found")
    rows = (await session.execute(
        select(RiskScore).where(RiskScore.entity_id == e.id).order_by(RiskScore.created_at.desc()).limit(200)
    )).scalars().all()

    history = [
        {
            "id": str(r.id),
            "overall_score": float(r.overall_score),
            "component_scores": r.component_scores,
            "risk_factors": r.risk_factors,
            "model_version": r.model_version,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    trend = [
        {
            "timestamp": h["created_at"],
            "overall_score": h["overall_score"],
            "ml_score": float((h["component_scores"] or {}).get("ml_score", 0.0)),
            "rule_score": float((h["component_scores"] or {}).get("rule_score", 0.0)),
            "behavioral_score": float((h["component_scores"] or {}).get("behavioral_score", 0.0)),
            "network_score": float((h["component_scores"] or {}).get("network_score", 0.0)),
        }
        for h in reversed(history[:90])
    ]

    latest = rows[0] if rows else None
    return {
        "entity_id": str(e.id),
        "risk_score": float(latest.overall_score) if latest else (float(e.risk_score) if e.risk_score is not None else 0.0),
        "risk_level": _enum_to_value(e.risk_level),
        "kyc_status": _enum_to_value(e.kyc_status),
        "contributing_factors": latest.risk_factors if latest else [],
        "component_scores": latest.component_scores if latest else {},
        "history": history,
        "trend": trend,
    }


@router.get("/{id}/network")
async def entity_network(id: str, session: AsyncSession = Depends(get_db), principal: dict[str, Any] = Depends(get_current_principal)) -> dict[str, Any]:
    ensure_entities_read(principal)
    e = await session.scalar(select(Entity).where(Entity.id == id))
    if not e:
        raise HTTPException(status_code=404, detail="Entity not found")
    out_rows = await session.execute(
        select(Transaction.destination_entity_id, func.count(Transaction.id).label("weight"))
        .where(Transaction.source_entity_id == e.id, Transaction.destination_entity_id.isnot(None))
        .group_by(Transaction.destination_entity_id)
        .order_by(func.count(Transaction.id).desc())
        .limit(100)
    )
    in_rows = await session.execute(
        select(Transaction.source_entity_id, func.count(Transaction.id).label("weight"))
        .where(Transaction.destination_entity_id == e.id, Transaction.source_entity_id.isnot(None))
        .group_by(Transaction.source_entity_id)
        .order_by(func.count(Transaction.id).desc())
        .limit(100)
    )
    neighbor_ids = {str(x[0]) for x in out_rows.all() if x[0] is not None}.union(
        {str(x[0]) for x in in_rows.all() if x[0] is not None}
    )
    neighbors = []
    if neighbor_ids:
        neighbors = (await session.execute(select(Entity).where(Entity.id.in_(list(neighbor_ids))))).scalars().all()
    neighbor_map = {str(n.id): n for n in neighbors}
    nodes = [{"id": e.external_id or str(e.id), "name": e.name, "risk_score": float(e.risk_score or 0.0), "is_primary": True}]
    for n in neighbors:
        nodes.append({"id": n.external_id or str(n.id), "name": n.name, "risk_score": float(n.risk_score or 0.0), "is_primary": False})
    edges: list[dict[str, Any]] = []
    for n_id, w in out_rows.all():
        if n_id is None:
            continue
        n = neighbor_map.get(str(n_id))
        if not n:
            continue
        edges.append({"source": e.external_id or str(e.id), "target": n.external_id or str(n.id), "weight": int(w or 0)})
    for n_id, w in in_rows.all():
        if n_id is None:
            continue
        n = neighbor_map.get(str(n_id))
        if not n:
            continue
        edges.append({"source": n.external_id or str(n.id), "target": e.external_id or str(e.id), "weight": int(w or 0)})
    return {"entity_id": str(e.id), "nodes": nodes, "edges": edges}


@router.get("/{id}/transaction-patterns")
async def entity_transaction_patterns(id: str, session: AsyncSession = Depends(get_db), principal: dict[str, Any] = Depends(get_current_principal)) -> dict[str, Any]:
    ensure_entities_read(principal)
    e = await session.scalar(select(Entity).where(Entity.id == id))
    if not e:
        raise HTTPException(status_code=404, detail="Entity not found")
    tx_rows = (await session.execute(
        select(Transaction)
        .where(or_(Transaction.source_entity_id == e.id, Transaction.destination_entity_id == e.id))
        .order_by(Transaction.processed_at.desc())
        .limit(2000)
    )).scalars().all()
    amounts = [float(t.amount or 0.0) for t in tx_rows]
    bins = {"0-100": 0, "100-500": 0, "500-1000": 0, "1000-5000": 0, "5000+": 0}
    hourly = {str(h): 0 for h in range(24)}
    geo: dict[str, int] = {}
    for t in tx_rows:
        amt = float(t.amount or 0.0)
        if amt < 100:
            bins["0-100"] += 1
        elif amt < 500:
            bins["100-500"] += 1
        elif amt < 1000:
            bins["500-1000"] += 1
        elif amt < 5000:
            bins["1000-5000"] += 1
        else:
            bins["5000+"] += 1
        if t.processed_at:
            hourly[str(t.processed_at.hour)] = hourly.get(str(t.processed_at.hour), 0) + 1
        cc = (t.country_code or "unknown").upper()
        geo[cc] = geo.get(cc, 0) + 1
    return {
        "entity_id": str(e.id),
        "tx_count": len(tx_rows),
        "amount_distribution": bins,
        "hourly_patterns": hourly,
        "geographic_spread": geo,
        "summary": {
            "avg_amount": (sum(amounts) / len(amounts)) if amounts else 0.0,
            "max_amount": max(amounts) if amounts else 0.0,
            "min_amount": min(amounts) if amounts else 0.0,
        },
    }


@router.post("/{id}/watchlist-screen")
async def entity_watchlist_screen(
    id: str,
    match_threshold: float = Query(0.8, ge=0.0, le=1.0),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_entities_write(principal)
    e = await session.scalar(select(Entity).where(Entity.id == id))
    if not e:
        raise HTTPException(status_code=404, detail="Entity not found")
    rows = (await session.execute(select(Watchlist).where(Watchlist.is_active == True))).scalars().all()  # noqa: E712
    matches: list[dict[str, Any]] = []
    target_name = e.name or ""
    for w in rows:
        score = _similarity(target_name, str(w.entity_name or ""))
        if score >= match_threshold:
            matches.append(
                {
                    "watchlist_id": str(w.id),
                    "list_name": w.list_name,
                    "list_type": _enum_to_value(w.list_type),
                    "entity_name": w.entity_name,
                    "match_score": score,
                }
            )
    matches.sort(key=lambda m: m["match_score"], reverse=True)
    if matches:
        e.is_watchlisted = True
        await session.commit()
    return {"entity_id": str(e.id), "matches": matches[:20], "threshold": match_threshold, "watchlisted": bool(matches)}


@router.put("/{entity_id}/watchlist")
async def update_entity_watchlist(
    entity_id: str,
    payload: WatchlistActionRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
) -> dict[str, Any]:
    ensure_entities_write(principal)
    e = await session.scalar(select(Entity).where(Entity.id == entity_id))
    if not e:
        raise HTTPException(status_code=404, detail="Entity not found")

    if payload.action == "add":
        e.is_watchlisted = True
        # Create an internal_blacklist watchlist entry for this entity
        entry = Watchlist(
            list_name="Internal Watchlist",
            list_type=WatchlistType.internal_blacklist,
            entity_name=e.name,
            entity_identifiers={"entity_id": str(e.id), "external_id": e.external_id or ""},
            source="manual",
            match_score=1.0,
            is_active=True,
        )
        session.add(entry)
        await session.commit()
        return {
            "entity_id": str(e.id),
            "is_watchlisted": True,
            "action": "add",
            "reason": payload.reason,
            "watchlist_entry_id": str(entry.id),
        }
    else:
        # Remove: set is_watchlisted=False and deactivate all matching internal entries
        e.is_watchlisted = False
        matching_entries = (
            await session.execute(
                select(Watchlist).where(
                    Watchlist.is_active.is_(True),
                    Watchlist.list_type == WatchlistType.internal_blacklist,
                    Watchlist.entity_identifiers["entity_id"].astext == str(e.id),
                )
            )
        ).scalars().all()
        for entry in matching_entries:
            entry.is_active = False
        await session.commit()
        return {
            "entity_id": str(e.id),
            "is_watchlisted": False,
            "action": "remove",
            "reason": payload.reason,
            "deactivated_entries": len(matching_entries),
        }

